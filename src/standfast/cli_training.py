"""CLI commands for training records, courses, sessions and matrix.

Split from cli_certifications when training grew its own planning
half; the record/list/expiring commands keep their exact arguments.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    make_dispatch,
    optional_date,
)
from standfast.errors import ValidationError
from standfast.store import Database
from standfast.training import expiring_training, list_training, record_training
from standfast.training_bookings import book_member, cancel_booking, list_bookings
from standfast.training_completion import complete_session
from standfast.training_courses import (
    cancel_session,
    create_course,
    get_course,
    get_session,
    list_courses,
    list_sessions,
    reschedule_session,
    schedule_session,
    set_course_status,
)
from standfast.training_matrix import expiry_forecast, session_fill_report, training_matrix
from standfast.validate import parse_date

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "record completed training",
        (
            ("--member-id", {"type": int, "required": True}),
            ("--title", {"required": True}),
            ("--completed-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--provider", {}),
            ("--expires-on", {"help": "refresher expiry, ISO date"}),
            ("--result", {"choices": ["pass", "fail", "attended"], "default": "attended"}),
            ("--code", {"help": "certification type this training supports"}),
            ("--reference", {}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list training records",
        (
            ("--member-id", {"type": int}),
            ("--crew-id", {"type": int}),
            ("--result", {"choices": ["pass", "fail", "attended"]}),
        ),
    ),
    (
        "expiring",
        "training expired or expiring soon",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            ("--within-days", {"type": int, "default": 90}),
        ),
    ),
    (
        "course-add",
        "add a training course to the catalogue",
        (
            ("--code", {"required": True}),
            ("--title", {"required": True}),
            ("--duration-minutes", {"type": int, "required": True}),
            ("--provider", {}),
            ("--certification-code", {"help": "card type a pass can lead to"}),
            ("--validity-months", {"type": int}),
            ("--notes", {}),
        ),
    ),
    ("courses", "list training courses", (("--status", {"choices": ["active", "inactive"]}),)),
    ("course", "show one training course", (("course_id", {"type": int}),)),
    (
        "course-status",
        "activate or deactivate a course",
        (("course_id", {"type": int}), ("status", {"choices": ["active", "inactive"]})),
    ),
    (
        "session-add",
        "schedule a training session",
        (
            ("--course-code", {"required": True}),
            ("--starts-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--start-time", {"required": True, "help": "HH:MM"}),
            ("--end-time", {"required": True, "help": "HH:MM"}),
            ("--capacity", {"type": int, "required": True}),
            ("--location", {}),
            ("--trainer", {}),
            ("--notes", {}),
        ),
    ),
    (
        "sessions",
        "list training sessions",
        (
            ("--status", {"choices": ["scheduled", "completed", "cancelled"]}),
            ("--course-code", {}),
            ("--from", {"dest": "from_date"}),
            ("--to", {"dest": "to_date"}),
        ),
    ),
    ("session", "show one session with bookings", (("session_id", {"type": int}),)),
    (
        "session-cancel",
        "cancel a session and its live bookings",
        (("session_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "session-reschedule",
        "move a session, re-checking booked members for clashes",
        (
            ("session_id", {"type": int}),
            ("--starts-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--start-time", {"required": True, "help": "HH:MM"}),
            ("--end-time", {"required": True, "help": "HH:MM"}),
            ("--reason", {"required": True}),
        ),
    ),
    (
        "book",
        "book a member onto a session (waitlists when full)",
        (
            ("--session-id", {"type": int, "required": True}),
            ("--member-id", {"type": int, "required": True}),
        ),
    ),
    (
        "bookings",
        "list bookings",
        (
            ("--session-id", {"type": int}),
            ("--member-id", {"type": int}),
            ("--status", {}),
        ),
    ),
    (
        "booking-cancel",
        "cancel a booking (promotes the waitlist head)",
        (("booking_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "complete",
        "complete a session with a result per booked member",
        (
            ("session_id", {"type": int}),
            (
                "--result",
                {
                    "action": "append",
                    "dest": "results",
                    "metavar": "MEMBER:RESULT",
                    "help": "repeatable; RESULT is pass, fail, attended or no_show",
                },
            ),
            (
                "--grant-certifications",
                {
                    "action": "store_true",
                    "help": "grant the course's card type to members who passed",
                },
            ),
        ),
    ),
    (
        "matrix",
        "member x required-card training matrix",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            ("--warning-days", {"type": int}),
            ("--crew-id", {"type": int}),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "training-matrix",
        "member x required-card training matrix",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            ("--warning-days", {"type": int}),
            ("--crew-id", {"type": int}),
        ),
    ),
    (
        "training-expiry",
        "required cards expiring soon, booked or not",
        (
            ("--as-of", {"help": "ISO date (default: today)"}),
            ("--within-days", {"type": int, "default": 180}),
        ),
    ),
    (
        "training-sessions",
        "upcoming sessions with fill ratio",
        (("--from", {"dest": "from_date", "help": "ISO date (default: today)"}),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "training", "training records, courses and sessions", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


def _parse_results(raw: list[str] | None) -> dict[int, str]:
    results: dict[int, str] = {}
    for item in raw or []:
        member, separator, result = item.partition(":")
        if not separator or not member.isdigit():
            raise ValidationError(
                f"result must be MEMBER:RESULT: {item!r}", code="training_result_invalid"
            )
        member_id = int(member)
        if member_id in results:
            raise ValidationError(
                f"duplicate result for member {member_id}", code="training_result_duplicate"
            )
        results[member_id] = result.strip().lower()
    return results


def _complete(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> object:
    return complete_session(
        db,
        actor=actor(args),
        session_id=args.session_id,
        results=_parse_results(args.results),
        grant_certifications=args.grant_certifications,
    )


def _matrix(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> object:
    return training_matrix(
        db,
        as_of=optional_date(args.as_of, "as-of date"),
        warning_days=args.warning_days,
        crew_id=args.crew_id,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("training", "record"): lambda db, args, actor: record_training(
        db,
        actor=actor(args),
        member_id=args.member_id,
        title=args.title,
        completed_on=parse_date(args.completed_on, field="completed date"),
        provider=args.provider,
        expires_on=optional_date(args.expires_on, "expiry date"),
        result=args.result,
        code=args.code,
        reference=args.reference,
        notes=args.notes,
    ),
    ("training", "list"): lambda db, args, actor: list_training(
        db, member_id=args.member_id, crew_id=args.crew_id, result=args.result
    ),
    ("training", "expiring"): lambda db, args, actor: expiring_training(
        db,
        as_of=optional_date(args.as_of, "as-of date"),
        within_days=args.within_days,
    ),
    ("training", "course-add"): lambda db, args, actor: create_course(
        db,
        actor=actor(args),
        code=args.code,
        title=args.title,
        duration_minutes=args.duration_minutes,
        provider=args.provider,
        certification_code=args.certification_code,
        validity_months=args.validity_months,
        notes=args.notes,
    ),
    ("training", "courses"): lambda db, args, actor: list_courses(db, status=args.status),
    ("training", "course"): lambda db, args, actor: get_course(db, args.course_id),
    ("training", "course-status"): lambda db, args, actor: set_course_status(
        db, actor=actor(args), course_id=args.course_id, status=args.status
    ),
    ("training", "session-add"): lambda db, args, actor: schedule_session(
        db,
        actor=actor(args),
        course_code=args.course_code,
        starts_on=parse_date(args.starts_on, field="session date"),
        start_time=args.start_time,
        end_time=args.end_time,
        capacity=args.capacity,
        location=args.location,
        trainer=args.trainer,
        notes=args.notes,
    ),
    ("training", "sessions"): lambda db, args, actor: list_sessions(
        db,
        status=args.status,
        course_code=args.course_code,
        from_date=optional_date(args.from_date, "from date"),
        to_date=optional_date(args.to_date, "to date"),
    ),
    ("training", "session"): lambda db, args, actor: get_session(db, args.session_id),
    ("training", "session-cancel"): lambda db, args, actor: cancel_session(
        db, actor=actor(args), session_id=args.session_id, reason=args.reason
    ),
    ("training", "session-reschedule"): lambda db, args, actor: reschedule_session(
        db,
        actor=actor(args),
        session_id=args.session_id,
        starts_on=parse_date(args.starts_on, field="session date"),
        start_time=args.start_time,
        end_time=args.end_time,
        reason=args.reason,
    ),
    ("training", "book"): lambda db, args, actor: book_member(
        db, actor=actor(args), session_id=args.session_id, member_id=args.member_id
    ),
    ("training", "bookings"): lambda db, args, actor: list_bookings(
        db, session_id=args.session_id, member_id=args.member_id, status=args.status
    ),
    ("training", "booking-cancel"): lambda db, args, actor: cancel_booking(
        db, actor=actor(args), booking_id=args.booking_id, reason=args.reason
    ),
    ("training", "complete"): _complete,
    ("training", "matrix"): _matrix,
    ("report", "training-matrix"): _matrix,
    ("report", "training-expiry"): lambda db, args, actor: expiry_forecast(
        db, as_of=optional_date(args.as_of, "as-of date"), within_days=args.within_days
    ),
    ("report", "training-sessions"): lambda db, args, actor: session_fill_report(
        db, from_date=optional_date(args.from_date, "from date")
    ),
}

dispatch = make_dispatch(_HANDLERS)
