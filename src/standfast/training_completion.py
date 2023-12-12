"""Completing a training session: results become evidence.

The operator supplies a result for every booked member -- pass,
fail, attended, or no_show -- and completion is all-or-nothing:
a missing or extra result refuses the whole completion, so a
session can never be half-recorded. Each attended member gets a
training record (expiry from the course validity cycle); a pass
on a course supporting a certification type grants the card only
when ``grant_certifications`` is explicitly set, because
attendance alone has never put anyone on a scaffold. Waitlisted
members are cancelled as not admitted.
"""

from __future__ import annotations

from datetime import date

from standfast.certifications import expiry_for, grant_certification
from standfast.errors import StateError, ValidationError
from standfast.store import Database, Row, fetch_all
from standfast.training import record_training
from standfast.training_bookings import booking_row
from standfast.training_courses import course_row, session_row
from standfast.validate import require_actor

RESULTS = ("pass", "fail", "attended", "no_show")


def complete_session(
    db: Database,
    *,
    actor: str,
    session_id: int,
    results: dict[int, str],
    grant_certifications: bool = False,
) -> Row:
    actor = require_actor(actor)
    for member_id, result in results.items():
        if result not in RESULTS:
            raise ValidationError(
                f"result for member {member_id} must be one of {', '.join(RESULTS)}: {result!r}",
                code="training_result_invalid",
            )
    with db.transaction() as conn:
        session = session_row(conn, session_id)
        if session["status"] != "scheduled":
            raise StateError(
                f"training session {session_id} is {session['status']} and cannot complete",
                code="training_session_not_scheduled",
            )
        course = course_row(conn, int(session["course_id"]))
        if grant_certifications and course["certification_type_id"] is None:
            raise ValidationError(
                f"course {course['code']} supports no certification type;"
                " there is no card to grant",
                code="training_no_certification_type",
            )
        booked = fetch_all(
            conn,
            "SELECT b.id, b.member_id, m.name AS member_name FROM training_bookings b"
            " JOIN crew_members m ON m.id = b.member_id"
            " WHERE b.session_id = ? AND b.status = 'booked' ORDER BY b.id",
            (session_id,),
        )
        booked_ids = {int(row["member_id"]) for row in booked}
        supplied = set(results)
        if supplied != booked_ids:
            missing = sorted(booked_ids - supplied)
            extra = sorted(supplied - booked_ids)
            parts = []
            if missing:
                parts.append(f"missing results for member(s) {missing}")
            if extra:
                parts.append(f"results for unbooked member(s) {extra}")
            raise ValidationError(
                "completion needs exactly one result per booked member: " + "; ".join(parts),
                code="training_results_mismatch",
            )
        completed_on = date.fromisoformat(str(session["starts_on"]))
        outcomes: list[Row] = []
        for booking in booked:
            member_id = int(booking["member_id"])
            result = results[member_id]
            if result == "no_show":
                conn.execute(
                    "UPDATE training_bookings SET status = 'no_show', decided_by = ?,"
                    " decided_at = ? WHERE id = ?",
                    (actor, db.now_iso(), int(booking["id"])),
                )
                outcomes.append(
                    {
                        "member_id": member_id,
                        "member_name": booking["member_name"],
                        "result": result,
                        "training_record_id": None,
                        "certification_id": None,
                    }
                )
                continue
            record = record_training(
                db,
                actor=actor,
                member_id=member_id,
                title=str(course["title"]),
                completed_on=completed_on,
                provider=course["provider"],
                expires_on=expiry_for(completed_on, course["validity_months"]),
                result=result,
                code=course["certification_code"],
                reference=f"session:{session_id}",
            )
            certification_id = None
            if grant_certifications and result == "pass":
                card = grant_certification(
                    db,
                    actor=actor,
                    member_id=member_id,
                    code=str(course["certification_code"]),
                    issued_on=completed_on,
                    issuer=course["provider"],
                    reference=f"session:{session_id}",
                )
                certification_id = int(card["id"])
            conn.execute(
                "UPDATE training_bookings SET status = 'attended', result = ?,"
                " training_record_id = ?, certification_id = ?, decided_by = ?,"
                " decided_at = ? WHERE id = ?",
                (
                    result,
                    int(record["id"]),
                    certification_id,
                    actor,
                    db.now_iso(),
                    int(booking["id"]),
                ),
            )
            outcomes.append(
                {
                    "member_id": member_id,
                    "member_name": booking["member_name"],
                    "result": result,
                    "training_record_id": int(record["id"]),
                    "certification_id": certification_id,
                }
            )
        not_admitted = conn.execute(
            "UPDATE training_bookings SET status = 'cancelled',"
            " cancel_reason = 'session completed; not admitted from waitlist',"
            " decided_by = ?, decided_at = ?"
            " WHERE session_id = ? AND status = 'waitlisted'",
            (actor, db.now_iso(), session_id),
        ).rowcount
        conn.execute(
            "UPDATE training_sessions SET status = 'completed', completed_by = ?,"
            " completed_at = ? WHERE id = ?",
            (actor, db.now_iso(), session_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="training.session_complete",
            entity_type="training_session",
            entity_id=session_id,
            detail={
                "course": course["code"],
                "outcomes": {str(o["member_id"]): o["result"] for o in outcomes},
                "certifications_granted": sum(
                    1 for o in outcomes if o["certification_id"] is not None
                ),
                "waitlist_not_admitted": not_admitted,
            },
        )
        result_row = session_row(conn, session_id)
        result_row["outcomes"] = outcomes
        result_row["waitlist_not_admitted"] = not_admitted
        result_row["bookings"] = [
            booking_row(conn, int(row["id"]))
            for row in fetch_all(
                conn,
                "SELECT id FROM training_bookings WHERE session_id = ? ORDER BY id",
                (session_id,),
            )
        ]
        return result_row
