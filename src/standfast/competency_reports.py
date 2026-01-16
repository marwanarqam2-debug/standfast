"""Competency gap, expiry and booking-suggestion reports.

The gap report is the matrix read against evidence: every active
member, every requirement for their role, held level from the
latest live assessment, and the shortfall in levels. ``met``
needs held >= required; anything else names why -- ``missing``
(never assessed), ``expired`` (latest assessment lapsed) or
``below_level``. A member already booked on a future session for
the course is flagged, so the report distinguishes "gap, nobody
acting" from "gap, refresher booked".

Suggestions group gaps by course and propose one draft session
per course sized to the cohort. Applying them creates the draft
sessions and books the members; publishing (confirming the date)
stays a separate, explicit step.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.competency import LEVEL_NAMES, held_level, latest_assessments
from standfast.errors import StandfastError, ValidationError
from standfast.money import basis_points
from standfast.store import Database, Row, fetch_all
from standfast.training_bookings import book_member
from standfast.training_courses import schedule_session
from standfast.validate import require_actor


def _gap_rows(db: Database, *, as_of: date) -> list[Row]:
    with db.read() as conn:
        requirements = fetch_all(
            conn,
            "SELECT r.role, r.course_id, r.required_level, c.code AS course_code,"
            " c.title AS course_title FROM competency_requirements r"
            " JOIN training_courses c ON c.id = r.course_id ORDER BY r.role, c.code",
        )
        members = fetch_all(
            conn,
            "SELECT m.id, m.name, m.role, m.crew_id, cr.name AS crew_name"
            " FROM crew_members m JOIN crews cr ON cr.id = m.crew_id"
            " WHERE m.active = 1 ORDER BY m.name, m.id",
        )
        latest = latest_assessments(conn, as_of=as_of)
        booked = fetch_all(
            conn,
            "SELECT b.member_id, s.course_id, MIN(s.starts_on) AS next_on"
            " FROM training_bookings b JOIN training_sessions s ON s.id = b.session_id"
            " WHERE b.status = 'booked' AND s.status IN ('draft', 'scheduled')"
            " AND s.starts_on >= ? GROUP BY b.member_id, s.course_id",
            (as_of.isoformat(),),
        )
    next_booking = {
        (int(row["member_id"]), int(row["course_id"])): str(row["next_on"]) for row in booked
    }
    by_role: dict[str, list[Row]] = {}
    for requirement in requirements:
        by_role.setdefault(str(requirement["role"]), []).append(requirement)
    rows: list[Row] = []
    for member in members:
        for requirement in by_role.get(str(member["role"]), []):
            course_id = int(requirement["course_id"])
            assessment = latest.get((int(member["id"]), course_id))
            held, state = held_level(assessment, as_of=as_of)
            required = int(requirement["required_level"])
            if held >= required:
                state = "met"
            elif state == "held":
                state = "below_level"
            rows.append(
                {
                    "member_id": int(member["id"]),
                    "member_name": member["name"],
                    "role": member["role"],
                    "crew_id": int(member["crew_id"]),
                    "crew_name": member["crew_name"],
                    "course_id": course_id,
                    "course_code": requirement["course_code"],
                    "course_title": requirement["course_title"],
                    "required_level": required,
                    "required_level_name": LEVEL_NAMES[required],
                    "held_level": held,
                    "held_level_name": LEVEL_NAMES.get(held),
                    "gap_levels": max(0, required - held),
                    "state": state,
                    "assessed_on": assessment["assessed_on"] if assessment else None,
                    "expires_on": assessment["expires_on"] if assessment else None,
                    "next_session_on": next_booking.get((int(member["id"]), course_id)),
                }
            )
    return rows


def gap_report(db: Database, *, as_of: date | None = None) -> Row:
    """Every member x requirement cell, with the shortfall stated."""
    effective = as_of or date.today()
    rows = _gap_rows(db, as_of=effective)
    by_state = {state: 0 for state in ("met", "below_level", "expired", "missing")}
    for row in rows:
        by_state[str(row["state"])] += 1
    gaps = [row for row in rows if row["state"] != "met"]
    return {
        "as_of": effective.isoformat(),
        "cells": len(rows),
        "by_state": by_state,
        "met_rate_bp": basis_points(by_state["met"], len(rows)),
        "gaps": gaps,
        "gap_count": len(gaps),
        "gaps_without_booking": sum(1 for row in gaps if row["next_session_on"] is None),
        "rows": rows,
    }


def expiry_forecast(db: Database, *, as_of: date | None = None, within_days: int = 180) -> Row:
    """Load-bearing assessments expiring inside the window, by month.

    Only the latest assessment per member/course counts: an older
    assessment expiring is history, not a coming gap. An expiry
    that drops a member below their role requirement is flagged
    ``creates_gap``; one with headroom is not.
    """
    if within_days < 0:
        raise ValidationError(
            f"within-days must not be negative: {within_days}", code="within_days_invalid"
        )
    effective = as_of or date.today()
    horizon = effective + timedelta(days=within_days)
    with db.read() as conn:
        latest = latest_assessments(conn, as_of=effective)
        requirements = {
            (str(row["role"]), int(row["course_id"])): int(row["required_level"])
            for row in fetch_all(
                conn, "SELECT role, course_id, required_level FROM competency_requirements"
            )
        }
    expiring: list[Row] = []
    for assessment in latest.values():
        expires = assessment["expires_on"]
        if expires is None:
            continue
        expires_on = date.fromisoformat(str(expires))
        if not (effective <= expires_on <= horizon):
            continue
        required = requirements.get((str(assessment["member_role"]), int(assessment["course_id"])))
        expiring.append(
            {
                "member_id": int(assessment["member_id"]),
                "member_name": assessment["member_name"],
                "role": assessment["member_role"],
                "course_code": assessment["course_code"],
                "level": int(assessment["level"]),
                "level_name": LEVEL_NAMES[int(assessment["level"])],
                "assessed_on": assessment["assessed_on"],
                "expires_on": expires,
                "days_to_expiry": (expires_on - effective).days,
                "required_level": required,
                "required_level_name": LEVEL_NAMES[required] if required else None,
                "creates_gap": required is not None and int(assessment["level"]) >= required,
            }
        )
    expiring.sort(key=lambda row: (str(row["expires_on"]), str(row["member_name"])))
    by_month: dict[str, int] = {}
    for row in expiring:
        month = str(row["expires_on"])[:7]
        by_month[month] = by_month.get(month, 0) + 1
    return {
        "as_of": effective.isoformat(),
        "within_days": within_days,
        "expiring": expiring,
        "expiring_count": len(expiring),
        "creates_gap_count": sum(1 for row in expiring if row["creates_gap"]),
        "by_month": [{"month": month, "count": by_month[month]} for month in sorted(by_month)],
    }


def booking_suggestions(db: Database, *, as_of: date | None = None) -> Row:
    """One proposed draft session per course with unbooked gaps."""
    effective = as_of or date.today()
    gaps = [
        row
        for row in _gap_rows(db, as_of=effective)
        if row["state"] != "met" and row["next_session_on"] is None
    ]
    by_course: dict[str, list[Row]] = {}
    for row in gaps:
        by_course.setdefault(str(row["course_code"]), []).append(row)
    suggestions = [
        {
            "course_code": code,
            "course_title": members[0]["course_title"],
            "member_count": len(members),
            "suggested_capacity": len(members),
            "members": [
                {
                    "member_id": row["member_id"],
                    "member_name": row["member_name"],
                    "role": row["role"],
                    "state": row["state"],
                    "gap_levels": row["gap_levels"],
                }
                for row in members
            ],
        }
        for code, members in sorted(by_course.items())
    ]
    return {
        "as_of": effective.isoformat(),
        "suggestions": suggestions,
        "course_count": len(suggestions),
        "member_count": sum(int(item["member_count"]) for item in suggestions),
    }


def apply_suggestions(
    db: Database,
    *,
    actor: str,
    starts_on: date,
    start_time: str = "09:00",
    end_time: str = "17:00",
    as_of: date | None = None,
) -> Row:
    """Create one draft session per suggested course and book the cohort.

    Draft, not scheduled: the date is a proposal until someone
    publishes. Members are booked onto the draft so the cohort is
    recorded; a member who cannot be booked (clash, inactive) is
    named in ``skipped`` with the reason, never silently dropped,
    and the rest of the cohort still books.
    """
    actor = require_actor(actor)
    effective = as_of or date.today()
    suggestions = booking_suggestions(db, as_of=effective)["suggestions"]
    created: list[Row] = []
    for suggestion in suggestions:
        try:
            session = schedule_session(
                db,
                actor=actor,
                course_code=str(suggestion["course_code"]),
                starts_on=starts_on,
                start_time=start_time,
                end_time=end_time,
                capacity=int(suggestion["suggested_capacity"]),
                notes="Competency gap cohort (draft -- publish to confirm)",
                draft=True,
            )
        except StandfastError as exc:
            created.append(
                {
                    "course_code": suggestion["course_code"],
                    "session_id": None,
                    "starts_on": starts_on.isoformat(),
                    "status": "skipped",
                    "booked": [],
                    "skipped": [
                        {
                            "member_id": member["member_id"],
                            "member_name": member["member_name"],
                            "reason": str(exc),
                        }
                        for member in suggestion["members"]
                    ],
                }
            )
            continue
        booked: list[Row] = []
        skipped: list[Row] = []
        for member in suggestion["members"]:
            try:
                booking = book_member(
                    db,
                    actor=actor,
                    session_id=int(session["id"]),
                    member_id=int(member["member_id"]),
                    today=effective,
                )
            except StandfastError as exc:  # named per member; cohort continues
                skipped.append(
                    {
                        "member_id": member["member_id"],
                        "member_name": member["member_name"],
                        "reason": str(exc),
                    }
                )
            else:
                booked.append(
                    {
                        "member_id": member["member_id"],
                        "member_name": member["member_name"],
                        "booking_id": int(booking["id"]),
                        "status": booking["status"],
                    }
                )
        created.append(
            {
                "course_code": suggestion["course_code"],
                "session_id": int(session["id"]),
                "starts_on": starts_on.isoformat(),
                "status": "draft",
                "booked": booked,
                "skipped": skipped,
            }
        )
    return {
        "as_of": effective.isoformat(),
        "starts_on": starts_on.isoformat(),
        "sessions": created,
        "session_count": len(created),
    }
